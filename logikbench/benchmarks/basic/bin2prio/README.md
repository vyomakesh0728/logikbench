# Binary to One-Hot Priority Encoder

`bin2prio` converts a `DW`-bit binary request vector into a one-hot vector. The
highest asserted input bit wins. `valid` is asserted when any input bit is set.
The default width is 64 bits.

The implementation first propagates every set bit toward bit zero with a
logarithmic sequence of right shifts and OR operations. If bit `k` is the
highest set input, the resulting vector contains ones from bit `k` through bit
zero. ANDing that vector with the inverse of its one-bit right shift isolates
bit `k`.

The recursive `bin2prio_spread` generate hierarchy doubles the shift distance
at each level. This forms a parallel-prefix network with logarithmic logic
depth instead of a serial priority chain. The RTL is an original implementation
and was not copied from either reference below.

In ASIC synthesis, the prefix levels map to OR gates followed by the final
inversion and AND operation. The circuit uses combinational standard cells and
requires no flip-flops, DSPs, or memories. FPGA synthesis should use LUTs only.

The Verilog-2005 self-checking testbench is
`testbench/test_bin2prio_smoke.v`.

## References

### Algorithm

- Henry S. Warren, Jr., *Hacker's Delight*, Addison-Wesley, 2002. The bit
  propagation techniques motivate spreading the highest set bit toward lower
  positions before isolating it.

### Hardware implementation

- Richard E. Ladner and Michael J. Fischer, "Parallel Prefix Computation,"
  *Journal of the ACM*, volume 27, number 4, 1980, pages 831-838,
  DOI 10.1145/322217.322232. The doubling structure is used to implement the
  propagation operation with logarithmic depth.
