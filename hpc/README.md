# Testing a Zen 3 vectorization rule on Perlmutter

Read the [results](REPORT.md), [research plan](PLAN.md) and
[vectorizer change](../rattle/compiler/backend/codegen/optimizing/passes/vector/src/wide/gain.rt).
This fork keeps the generic behavior by default. The optional build changes the
minimum length for a subset of double-precision loops in the existing x86-64
optimizer. It targets the [Perlmutter CPU nodes](https://docs.nersc.gov/systems/perlmutter/architecture/)
with AMD EPYC 7763 processors. It adds no instruction-set requirement, CPU
detection or new Rattle CLI option.

## Read the measurements locally

```bash
python3 -B hpc/analyze.py
```

Python 3.6 or newer and the standard library suffice. This checks the manifests,
test coverage, rotation, positive timings, HPL residual thresholds and paired
measurements and regenerates the six summaries in [results](results/).
The [application sources](https://github.com/dingp/rattle-hpl-osu/tree/d91cb870694aa6e5b2aa913a13c3b4174a486ae1)
and the [original nine-level comparison](https://github.com/dingp/rattle-hpl-osu/blob/d91cb870694aa6e5b2aa913a13c3b4174a486ae1/results/full-plan.md)
live in a separate repository.

## Reproduce on the cluster

Start in a full clone of this fork on Perlmutter, in a GNU programming environment.
The scheduler templates use `__SLURM_ACCOUNT__` and `__SLURM_CPU_QOS__`. Set
the two variables below to override those fields on submission. Choose a fresh
private scratch directory without spaces. The benchmark checkout may already exist.
The commands use the same pinned community seed that produced the preceding study.
Its digest is checked. Using an unofficial compiler still requires trusting the seed.
Only build code and use caches that you trust.

```bash
set -euo pipefail
export CPU_ACCOUNT='__SLURM_ACCOUNT__'
export CPU_QOS='__SLURM_CPU_QOS__'
export HPC_RUN=$(mktemp -d "$SCRATCH/rattle-hpc.XXXXXXXX")
export BENCHMARK_ROOT="$HPC_RUN/suite"
git clone https://github.com/dingp/rattle-hpl-osu.git "$BENCHMARK_ROOT"
(
    cd "$BENCHMARK_ROOT"
    git checkout --detach d91cb870694aa6e5b2aa913a13c3b4174a486ae1
    bash setup.sh --community-compiler
)
export SEED="$BENCHMARK_ROOT/.deps/rattle-3237c1496-x86_64-linux/rattle"
bash hpc/fetch.sh
```

### Build the compilers

Run the following from the fork root. Each submitted job uses a single CPU node for
at most 28 minutes. The build and checks run offline, with the upstream dependency
versions and compiler profile. Logs and binaries stay in the private run directory.

```bash
run_rattle_job() {
    local name=$1
    shift
    sbatch --wait --account="$CPU_ACCOUNT" --qos="$CPU_QOS" \
        --output="$HPC_RUN/$name-%j.log" "hpc/$name.sbatch" "$@"
}
run_rattle_job prepare
run_rattle_job proof generic
run_rattle_job proof zen3
run_rattle_job build
run_rattle_job selfhost
```

- [prepare.sbatch](prepare.sbatch) builds AnTT with the pinned Rust nightly and
  generates the ABI listings and logic and compiler hashes.
- [proof.sbatch](proof.sbatch) uses the seed to check the vector crate against
  the pinned dependency contracts, with the setting selected by its argument.
  A second invocation can reuse the unchanged dependencies from the first.
- [build.sbatch](build.sbatch) builds `$HPC_RUN/bin/upstream` from an archive of
  `3237c1496bb7566637d2bacf51c67d8c984d4e56`. It overlays the fork's `gain.rt`
  with `ZEN3` enabled in a private copy, regenerates the compiler source hash,
  rebuilds affected crates and their dependents, and links `$HPC_RUN/bin/zen3`.
  Both builds use upstream `-O3` and its checked-in profile. A mismatch in foreign
  imports or AnTT shims fails the build. [compile.py](compile.py) schedules
  independent crate steps concurrently. The build assumes this pinned dependency
  graph and the listed source changes. Extend the overlay and invalidation set if
  changing additional source files.
- [selfhost.sbatch](selfhost.sbatch) recompiles all 209 crates twice, starting
  from the experimental compiler, and compares the last two executables while
  reusing the same Rust host image.

For a separate application build, set `RATTLE="$HPC_RUN/bin/zen3"` and use a fresh
`BUILD_DIR` in the benchmark suite. Compiler interfaces carry a source hash.
The direct seeded build uses upstream's unproved linking path and skips its slow
reference bootstrap. Self-hosting checks reproducibility. The vector proof checks
the modified crate against its dependencies' contracts. Neither provides an
end-to-end theorem for the compiler, the C adapters, MPI, BLAS or the applications.

### Compare against Netlib HPL and OSU Micro-Benchmarks

Prepare the original references unless the suite already has matching
`build/levels/ref-{O0,O1,O2,O3,lto}` and `build/extra-reference` directories.

```bash
(
    cd "$BENCHMARK_ROOT"
    bash fetch-reference.sh
    python3 configure.py --account "$CPU_ACCOUNT" --cpu-qos "$CPU_QOS"
    sbatch --wait build/jobs/levels-build.sbatch ref
    sbatch --wait build/jobs/extra-reference.sbatch
)
run_rattle_job apps
run_rattle_job check
run_rattle_job probe
run_rattle_job panel
run_rattle_job levels
run_rattle_job hpl
run_rattle_job hpl replicate
run_rattle_job mpi
python3 -B hpc/analyze.py "$HPC_RUN/data"
```

Each benchmark job requests one or two CPU nodes and at most 28 minutes. For the
replication, use a second node pair and record whether the nodes differed.
`apps` compiles each program separately with the seed and both local compilers.
`check` tests small solves and MPI payloads. `probe` and the follow-up
`panel` scan run on a single pinned core.
`levels` compares the nine compiler settings on one HPL grid. `hpl` rotates the
optimized configurations and collects phase profiles separately. The replication
reverses the sequence of trial orders within each case.
`mpi` runs the full communication suite at matched `-O3` and checks deliberate
corruption outside the timing loop. Results use new files in `$HPC_RUN/data`.
Files in `hpc/results` are a snapshot from the reported study.
