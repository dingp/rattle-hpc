# A short-loop experiment on AMD Zen 3

20 December 2026 · [Reproduce](README.md) · [Study plan](PLAN.md) · [Measurements](results/)

**Keep the generic compiler as the default.** The experimental rule made a small
row update faster. On two independent pairs of Perlmutter CPU nodes, the median
change across 48 paired HPL solves with lookahead was **−0.04%**. The experimental
build won 23 pairs. All 18 MPI executables across nine compiler settings were
byte-identical between the two compilers.

## What changed

The [vectorizer](../rattle/compiler/backend/codegen/optimizing/passes/vector/src/wide/gain.rt)
can require two full vector iterations for selected forward loops that contain
double-precision multiply, add or subtract, and a store. The [assembly comparison](results/assembly.csv)
shows exactly two changed instructions in each affected HPL binary. A compare
against 4 became a compare against 8 in `hpl::panel::factor_one` and
`hpl::rh_hpl`. The existing scalar path now handles lengths 4–7. The same change
appears once in each isolated test. Arithmetic order, alias checks, vector
instructions and MPI calls stayed the same. This is a build-time tuning experiment
within the x86-64 backend. It makes no claim that the threshold is unique to Zen 3.

The [stock compiler built locally](results/compilers.sha256) matched the pinned
community seed byte for byte. All 28 corresponding programs, including the probe,
also matched. The [candidate compiled itself twice](results/selfhost.sha256)
and all three copies matched. The common Rust and AnTT image was built once with
the pinned toolchain. This experiment tested the release recipe and a Rattle
code-generation change. It did not benchmark recompiling Rust with native CPU flags.

## From one row to a panel

The [first probe](probe/probe.rt) updates a single hot row repeatedly.
The [follow-up](probe/panel.rt) walks 64 or 4,096 different rows with a stride
of 64 doubles, divides by a unit pivot, updates the next column and searches
for the maximum candidate. That test isolates local arithmetic and excludes MPI.
Both alternate which compiler runs first for 20 trials on one pinned core.

| Remaining doubles | Repeated row, aligned | Repeated row, +8 bytes | Scan, 64 rows | Scan, 4,096 rows |
|---:|---:|---:|---:|---:|
| 4 | +8.11% | +8.24% | −0.01% | +0.08% |
| 5 | +8.25% | +8.29% | +2.65% | +3.30% |
| 6 | +8.23% | +8.27% | +2.41% | +1.50% |
| 7 | +8.35% | +8.25% | +2.74% | +4.07% |

The table gives median paired throughput gains. The [repeated row](results/probe-summary.csv)
won 159 of 160 comparisons at these lengths. Reusing the same location creates
a dependency between successive updates. The [panel scan](results/panel-summary.csv)
shows why that number overstates the benefit across rows. The real packed panel
has at most six remaining doubles. Seven is a boundary test. See the
[panel instruction diff](results/panel.diff) and raw [row](results/probe.csv) and
[scan](results/panel.csv) observations.

## Distributed HPL

Each allocation ran all six orders of Netlib HPL 2.3, locally rebuilt stock Rattle
and the experimental compiler. The second allocation used different nodes and
reversed the sequence of orders. The following cases used `-O3`, BLAS back
substitution and one panel of lookahead with two physical cores per rank.
The first three numeric columns show median GFLOP/s on the first node pair.
The last three columns compare the experimental compiler with locally rebuilt stock.

| N / NB / grid | Netlib | Stock | Experiment | Pair A | Pair B | All 12 paired trials |
|---|---:|---:|---:|---:|---:|---:|
| 4096 / 64 / 2×2 | 150.18 | 137.03 | 136.39 | −0.52% | +0.18% | −0.27% |
| 4096 / 64 / 2×4 | 243.02 | 213.93 | 214.43 | +0.13% | +0.29% | +0.13% |
| 8192 / 64 / 2×4 | 287.37 | 274.66 | 274.22 | −0.21% | +0.31% | +0.11% |
| 8192 / 128 / 4×2 | 289.86 | 276.12 | 275.14 | −0.53% | +0.20% | −0.16% |

The median of the 24 paired changes was −0.32% on [pair A](results/study-summary.csv)
and +0.31% on [pair B](results/replicate-summary.csv). Each case on each pair
had wins and losses. The raw data retain the entire range from −18.92% to +5.15%.
Two node pairs give limited evidence about variability across the system.

At depth zero on 2×4, packed HPL changed by +0.10% and −0.14% on the two pairs.
Classic HPL changed by −0.11% and +0.24%. In separate instrumented solves,
elimination represented about **3.34%** of the summed mean phase times for
stock packed HPL on both pairs. This phase includes more work than the changed
loop. The first pair spent a median 7.96 ms in elimination and 123.11 ms in
the trailing matrix multiply. Those are per-rank means and include waits.
The [first](results/study.csv) and [second](results/replicate.csv) trial files
identify profiled rows by their phase name. Their times are excluded from throughput.

## Compiler levels

For N = 4096, NB = 64 and 2×4, the [level sweep](results/levels.csv) used
three rotated trials per setting, one physical core per rank, scalar back
substitution and zero lookahead. The table shows median GFLOP/s. GCC compiled
the C adapters and Netlib at the same setting. Rattle has no exact counterparts
to GCC `-O1` and `-O2`. The last column compares the two Rattle executables.

| GCC | Rattle | Netlib | Stock | Experiment | Code changed |
|---|---|---:|---:|---:|---|
| O0 | Baseline | 216.88 | 33.46 | 33.69 | No |
| O1 | Dev | 240.06 | 170.31 | 169.91 | No |
| O2 | Dev | 238.66 | 170.10 | 170.26 | No |
| O2 | O3 | 238.88 | 193.36 | 193.19 | Yes |
| O3 | O3 | 239.33 | 192.55 | 192.57 | Yes |
| O3 + LTO | O3 whole | 239.25 | 193.16 | 192.43 | Yes |
| O3 | Baseline | 238.97 | 33.56 | 34.06 | No |
| O3 | Dev | 239.01 | 169.05 | 169.58 | No |
| O3 | O3 whole | 239.87 | 193.14 | 192.93 | Yes |

The largest apparent [paired gain](results/levels-summary.csv), +1.54%, occurred
with identical baseline executables. The [binary hashes](results/binaries.csv)
help distinguish run-to-run variation from an actual code change.

## OSU Micro-Benchmarks

At matched `-O3`, three trial orders covered 16 modes and 255 mode-size
combinations, producing [2,295 observations](results/mpi.csv). The two Rattle
builds used identical binaries. The median absolute difference between their
per-case medians was **0.46%**. Only 244 of 255 were within 5% of each other.
That spread illustrates the noise in a three-trial network comparison.

Against OMB 7.5.3, 244 stock and 240 experimental medians were within 5%.
The difference in those counts cannot be attributed to this compiler rule.
The [per-size summary](results/mpi-summary.csv) reports pure communication
latency for nonblocking modes. The 32 KiB nonblocking allreduce took 22.26 µs
in OMB, 28.17 µs in stock and 28.30 µs in the experiment. This run kept the
original per-size buffer allocation. The earlier
[buffer reuse study](https://github.com/dingp/rattle-hpl-osu/blob/d91cb870694aa6e5b2aa913a13c3b4174a486ae1/results/full-plan.md#mpi-modes)
addresses that application-level difference.

## Evidence and limits

- [Generic](results/proof/generic.log) and [experimental](results/proof/zen3.log)
  vectorizer theorem and typing checks passed against 35 dependency contracts.
  They check correctness under the existing contracts. They do not certify the
  tuning decision's profitability, the compiler executable or the MPI applications.
- [22 regression configurations](results/checks.csv) passed. The [validation counts](results/validation.csv)
  cover 528 independent solves, 132 singular-system rejections and 120 invalid
  argument rejections. The [payload tests](results/payload.csv) rejected deliberate
  corruption in all five extended modes for both compilers.
- All 285 uninstrumented distributed solves passed. The largest scaled residual
  was below 0.00375 against a limit of 16. The paired Rattle results matched in
  reported residual and pivot count. Separate phase runs added 48 solves.
- Each paired gain is `100 × (experimental / stock − 1)` for rates, with the
  ratio reversed for times. Summaries take the median **after** pairing.
  The 5% MPI comparison uses absolute differences of medians relative to the
  stated comparator. No outliers were removed.
- [Inputs](results/inputs.sha256) match the published benchmark sources and
  reference build records. The environment used AMD EPYC 7763, GCC 14.3,
  Cray MPICH 9.1.0, LibSci 26.03.0 and one BLAS thread. Darshan was disabled.
  [Slurm accounting](results/jobs.csv) includes an initial build that failed
  because a generated codegen interface was read under its old name. The corrected
  build completed in 12 minutes 41 seconds. Each job used one or two nodes with a
  28-minute limit.

A useful follow-up would measure the larger update and communication phases on
larger matrices before changing another compiler cost. The evidence here supports
retaining this rule as an opt-in research configuration.
