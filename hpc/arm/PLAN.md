# Arm test design

The [Zen 3 experiment](../REPORT.md) asked whether a specialized compiler
optimization would accelerate a panel update and then an entire distributed
benchmark. On Arm the first dependency is a native path from Rattle to Arm.

## Establish the target

1. Inspect a compute allocation. Record the ISA, core topology, vector length,
   compiler, MPI stack and BLAS. Validate two-node launch and an MPI reduction.
2. Rebuild the pinned compiler on its x86-64 host with a graph-export hook.
   Copy the compiler's graphs to Arm. Preserve the Rattle applications, MPI
   adapters, BLAS operations and original correctness checks.
3. Lower reachable Mid operations and control flow to GNU C with explicit word
   semantics. Check the foreign declarations, signed arithmetic, bit casts,
   jumps, memory operations and failure paths before attributing differences
   to the target.

## Measure the target effect

- Use the same graphs with generic Armv8-A and Neoverse-V2 targets. Compile
  five matched GCC levels for both and for the official HPL and OMB packages.
  Hold the adapter target fixed except for whole-program link optimization.
- Compare single-row updates and panel scans on one pinned core. Include
  offsets, short tails, larger working sets, overlap checks, and controls that
  turn off SVE or tree vectorization. Inspect the emitted instructions.
- Run distributed correctness checks, including serial reference solutions,
  singular matrices, invalid parameters and deliberate payload corruption.
- Repeat all six orderings of the three HPL executables for each lookahead
  grid, then reverse the sequence on a separate pair of nodes. Compare
  uninstrumented solves separately from 11-phase timing diagnostics.
- Rotate all 16 MPI modes through three orders per level. Compare each
  mode and message size in its own unit. Repeat the O3 run independently.
- Exercise the original application experiments on the V2 build, including
  panel communication, back substitution, lookahead, HPL.dat, buffer
  lifetimes, and a two-rank GPU pilot with a device-buffer MPI check.

## Follow the evidence

The exported graphs exposed an unsigned conversion using packed lanes and
two floating-point constants. Treat replacement with a direct Arm conversion
as a separate exploratory intervention. Require exact structure and bitwise
checks, inspect actual instructions, and repeat the distributed comparisons
against the unchanged V2 baseline. Keep this transformation opt-in.

Use median paired changes within a case, record outliers, and retain every
timed sample from each completed design. An isolated speedup or a smaller
binary is insufficient evidence for changing the default. Report failures,
unavailable compiler features and the limits of the comparisons.
