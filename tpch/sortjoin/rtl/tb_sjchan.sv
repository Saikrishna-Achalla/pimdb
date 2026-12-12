// Replay testbench for the sorted-key join (tpch/sortjoin): pu_decoder + 16 PUs (HAS_JOIN = HAS_SETSEL = 1), each
// bank with its OWN row words (real lineitem columns, records dealt to the banks in runs of 32), a Global Buffer model
// shared by the channel, and the real command stream of one channel (PWGB / PLD GB / PSEL / PCMP / PCC / PLD ROW /
// PMC / PRD) in issue order. Every PRD word is compared with the functional model's bitmap word (gen_replay.py).
// Vectors (vec dir): n.txt; ctrl.hex (op[3:0] bank[7:4] addr[13:8] cc[16:14] pmc_dst[17] pmc_src[19:18]
// pmc_inv[20] pmc_op[22:21] gbidx[28:23] prd[29]); x.hex (16 lines per command, bank 0..15: the row word under the
// command, 0 for non-array commands); gb.hex (the 256-bit Global Buffer bus in the command's stage 2: the written
// word for PWGB; the testbench's buffer model supplies PLD GB's word); rd.hex (expected PRD word, 0 otherwise).
// Cycle t: command t at the decoder (stage 1, x of command t captured by the X register), gb of command t-1
// (stage 2), rd of command t-1 checked. Compile with -DDV for the direct-V-load variant (src_dv/).
`timescale 1ns/1ps
module tb_sjchan;
  import pu_pkg::*;
  parameter int MAXN = 120000;
  logic clk = 0, rst_n = 0;
  logic [31:0]  C [MAXN];
  logic [255:0] X [MAXN * 16];
  logic [255:0] G [MAXN], ERD [MAXN];
  logic [255:0] GBUF [64];          // the channel's Global Buffer: written by PWGB, read by PLD GB
  int n, errs = 0, prds = 0, ones = 0;
  string dir;
  logic cmd_valid; op_t cmd_op; logic [3:0] cmd_bank; logic [5:0] cmd_addr, cmd_gbidx; logic [2:0] cmd_cc;
  logic cmd_pmc_dst, cmd_pmc_inv; logic [1:0] cmd_pmc_src, cmd_pmc_op;
  logic x_en; op_t op; logic [5:0] addr; logic [2:0] cc; logic pmc_dst, pmc_inv, gb_w0; logic [1:0] pmc_src, pmc_op;
  logic [15:0] prd_sel;
  logic [255:0] xb [16];
  logic [255:0] gb, arr;
  logic [255:0] rd [16];
`ifdef DV
  logic gb_v;
`endif
  pu_decoder dec (.*);
  for (genvar b = 0; b < 16; b++) begin : g_b
    pu #(.HAS_JOIN(1), .HAS_SETSEL(1), .HAS_XREG(1)) u (
      .clk(clk), .x_en(x_en), .x(xb[b]), .op(op), .addr(addr), .cc(cc), .pmc_dst(pmc_dst), .pmc_src(pmc_src),
      .pmc_inv(pmc_inv), .pmc_op(pmc_op), .prd_sel(prd_sel[b]), .gb_w0(gb_w0),
`ifdef DV
      .gb_v(gb_v),
`endif
      .gb(gb), .arr_data(arr), .rd_data(rd[b]));
  end
  initial begin
    int fd, k;
    logic [31:0] c, cp;
    if (!$value$plusargs("VEC=%s", dir)) dir = "vec/q3";
    fd = $fopen({dir, "/n.txt"}, "r");
    k = $fscanf(fd, "%d", n);
    $fclose(fd);
    if (n > MAXN) $fatal(1, "too many commands");
    $readmemh({dir, "/ctrl.hex"}, C);
    $readmemh({dir, "/x.hex"}, X);
    $readmemh({dir, "/gb.hex"}, G);
    $readmemh({dir, "/rd.hex"}, ERD);
    cmd_valid = 0;
    cmd_op = OP_NOP;
    #3 rst_n = 1;
    #2;
    for (int t = 0; t <= n; t++) begin
      c = (t < n) ? C[t] : 32'd0;
      cmd_valid = (t < n);
      cmd_op = op_t'(c[3:0]);
      cmd_bank = c[7:4];
      cmd_addr = c[13:8];
      cmd_cc = c[16:14];
      cmd_pmc_dst = c[17];
      cmd_pmc_src = c[19:18];
      cmd_pmc_inv = c[20];
      cmd_pmc_op = c[22:21];
      cmd_gbidx = c[28:23];
      for (int b = 0; b < 16; b++) xb[b] = (t < n) ? X[t * 16 + b] : '0;
      if (t >= 1) begin
        cp = C[t-1];
        if (cp[3:0] == 4'd1) begin                 // PWGB: the bus carries the written word into buffer word gbidx
          gb = G[t-1];
          GBUF[cp[28:23]] = G[t-1];
        end else if (cp[3:0] == 4'd4) gb = GBUF[cp[28:23]];   // PLD GB: the buffer word
        else gb = '0;
      end else gb = '0;
      arr = {8{32'hA5C3_0F01 ^ t}};
      #1;
      if (t >= 1) begin
        cp = C[t-1];
        for (int b = 0; b < 16; b++) begin
          if (cp[29] && b == cp[7:4]) begin
            prds++;
            if (ERD[t-1] == {256{1'b1}}) ones++;
            if (rd[b] !== ERD[t-1]) begin
              errs++;
              if (errs < 10) $display("PRD mismatch cmd %0d bank %0d: got %h want %h", t - 1, b, rd[b], ERD[t-1]);
            end
          end else if (rd[b] !== arr) begin
            errs++;
            if (errs < 10) $display("read path not transparent cmd %0d bank %0d", t - 1, b);
          end
        end
      end
      #4 clk = 1;
      #5 clk = 0;
    end
    $display("RESULT sjchan %s: %0d commands, %0d PRD words compared, %0d errors", dir, n, prds, errs);
    if (errs != 0) $fatal(1, "FAIL");
    $finish;
  end
endmodule
