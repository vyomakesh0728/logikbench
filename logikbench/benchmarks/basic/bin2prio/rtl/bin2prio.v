//#############################################################################
// Copyright: Zero ASIC. All rights Reserved.
// Author: Andreas Olofsson
// License:  MIT (see LICENSE file in LogikBench repository)
//#############################################################################

module bin2prio #(parameter DW = 64)
   (
    input [DW-1:0]       in,   // binary input vector
    output wire [DW-1:0] out,  // one hot output
    output wire          valid // input vector!=0
    );


   wire [DW-1:0] spread;

   bin2prio_spread #(.DW(DW)) u_spread
     (
      .in                       (in),
      .out                      (spread)
      );

   assign out = spread & ~(spread >> 1);
   assign valid = spread[0];

endmodule

module bin2prio_spread #(parameter DW = 64, parameter SHIFT = 1)
   (
    input [DW-1:0]       in,
    output wire [DW-1:0] out
    );

   wire [DW-1:0] next_level;

   assign next_level = in | (in >> SHIFT);

   generate
      if (SHIFT < DW) begin : gen_next
         bin2prio_spread #(.DW(DW), .SHIFT(SHIFT * 2)) u_next
           (
            .in                       (next_level),
            .out                      (out)
            );
      end
      else begin : gen_done
         assign out = in;
      end
   endgenerate

endmodule
