# Zen 3 vectorization study

## Question

Does changing the entry cost for short double-precision loops on Perlmutter improve
HPL panel updates, overall solve throughput, or any of the OSU communication tests?

A local compiler build is the first control. Recompile the unmodified revision with
the pinned seed, then check whether their applications contain the same machine code.
A second build changes a single vectorizer decision. Keep all arithmetic, lane
semantics, register allocation, instruction selection and communication libraries
fixed. This isolates the choice to start the existing vector loop.

## Mechanism and predictions

The [packed factorization](https://github.com/dingp/rattle-hpl-osu/blob/d91cb870694aa6e5b2aa913a13c3b4174a486ae1/src/panel.rt#L148-L177)
processes groups of up to eight columns. The pivot and next candidate occupy the
first two slots. That leaves a row update of zero through six doubles. The stock
code can enter a four-lane loop at length four. With one vector and a tail, setup
and alias checks may cost more than the work they save. Requiring two vectors can
also lose throughput by replacing one vector with four scalar operations.

The experiment raises the minimum from one to two vector iterations for a
forward loop with a product and an addition or subtraction on doubles and a store.
The tests inspect instructions in one turn. They do not require the store to use
the product or prove a unit memory stride. Division and unary floating operations
in the turn exclude it. Existing longer minima have priority.

1. **Compiler control**. Hash complete ELF files and their Rattle code separately
   for the community seed, the local unmodified compiler and the experimental
   compiler. Diff the instructions and check for a changed bound in the intended
   functions. No ISA extensions are added.
2. **Proof and correctness**. Check the vector crate's contracts, theorem and MIR
   typing under both settings. Verify short, empty, misaligned and overlapping row
   updates. Check solutions, pivot counts, residuals, singular systems, bad inputs
   and MPI payloads outside the timing comparisons.
3. **Isolated update**. Alternate compiler order over 20 trials on one pinned
   core. Inspect four through seven elements, with smaller and larger lengths as
   controls. Compare aligned and one-double-offset arrays. Keep the arrays hot.
4. **Distributed HPL**. Test all nine existing GCC/Rattle combinations at fixed
   N = 4096, NB = 64, grid 2 × 4. Compare the four tuned depth-one cases with
   Netlib at the same depth. Contrast packed and classic depth-zero panels and
   collect phase data in separate runs. Preserve identical core bindings within
   each comparison.
5. **Communication control**. Run all 16 MPI benchmarks at matched O3 against
   OSU Micro-Benchmarks. Interpret timings in light of the binary comparisons.
   Identical CPU code provides a direct measure of run-to-run variability.
6. **Decision**. Keep tuning opt-in unless a gain survives end-to-end measurements,
   independent allocations and correctness checks. Distinguish observed speedups
   from a mechanism established by assembly and controls. A null or negative
   result is publishable.

The experiment uses CPU nodes only. Each job requests one or two nodes for up to
28 minutes. None of the results establish portability to other microarchitectures.

## Follow-up tests

The initial repeated-row result motivated a scan of 64 and 4,096 different rows.
This test adds the panel's division and pivot candidate search to the loop under
study. A second allocation repeats the HPL study with the sequence of trial orders
reversed, to check whether any effect carries over to a different node pair.
