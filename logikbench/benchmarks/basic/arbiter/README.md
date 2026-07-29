# Fixed-Priority Arbiter

`arbiter` accepts an `N`-bit request vector and emits a one-hot grant vector.
Request bit zero has the highest priority. The default width is 16 bits.

Each grant bit is independent combinational hardware. `grant[0]` follows
`request[0]`. Every other grant is its request ANDed with the inverse of the
reduction OR of all higher-priority requests. This preserves fixed priority and
allows synthesis to balance the reduction logic instead of interpreting a
serial procedural scan.

The design maps to combinational reduction, inversion, and AND gates in an
ASIC. FPGA synthesis should use LUTs only. It contains no flip-flops, DSPs, or
memories.

The RTL is an original implementation and was not copied from either reference
below. Its Verilog-2005 self-checking testbench is
`testbench/test_arbiter_smoke.v`.

## References

### Algorithm

- William J. Dally and Brian Towles, *Principles and Practices of
  Interconnection Networks*, Morgan Kaufmann, 2004. The fixed-priority
  arbitration rule determines which request receives the one-hot grant.

### Hardware implementation

- Richard E. Ladner and Michael J. Fischer, "Parallel Prefix Computation,"
  *Journal of the ACM*, volume 27, number 4, 1980, pages 831-838,
  DOI 10.1145/322217.322232. Balanced reduction logic motivates exposing the
  higher-priority request reductions as parallel combinational expressions.
