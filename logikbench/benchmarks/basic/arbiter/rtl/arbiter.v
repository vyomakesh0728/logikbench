//#############################################################################
// Copyright: Zero ASIC. All rights Reserved.
// Author: Andreas Olofsson
// License:  MIT (see LICENSE file in LogikBench repository)
//#############################################################################

module arbiter #(parameter N = 16)
   (
    input [N-1:0]      request, // request inputs, [0] is highest priority
    output wire [N-1:0] grant   // one hot grant vector
    );

   genvar i;

   assign grant[0] = request[0];

   generate
      for (i = 1; i < N; i = i + 1) begin : gen_grant
         assign grant[i] = request[i] & ~(|request[i-1:0]);
      end
   endgenerate

endmodule
