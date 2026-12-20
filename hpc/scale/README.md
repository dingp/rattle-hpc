# Build and measure on Arm compute nodes

[Native tools](../native/README.md) · [Compiler exports](../arm/README.md)

First generate the Mid and direct assembly inputs using the host
instructions in the [export guide](../arm/README.md). Work from the root
of the prepared checkout. Keep the run directory outside the repository.

## Stage and submit

Use a shared directory visible to AArch64 compute nodes. Staging fetches the
[pinned benchmark source](https://github.com/dingp/rattle-hpl-osu/tree/d91cb870694aa6e5b2aa913a13c3b4174a486ae1),
Netlib HPL 2.3, OMB 7.5.3, and the AArch64 rustc and standard library archives
from the [Rust 1.92.0 release](https://static.rust-lang.org/dist/channel-rust-1.92.0.toml).
It checks package and graph hashes. The compiler and benchmarks build inside
Slurm allocations. The compute nodes need no public network access.

```bash
work="$HOME/grace-rattle-run"
bash hpc/scale/stage.sh "$work"
cd "$work"
# For a full campaign set NODES to an approved allocation size.
bash hpc/scale/run.sh "${NODES:?Set the permitted node count}"
```

[run.sh](run.sh) waits for each job, stops on failure and puts the new
CSVs in `scale/measurements/`. Keep the submitting shell open. Each job
requests at most 28 minutes. Use a fresh run directory for each campaign.
Allow 128 CPU cores per node for a 64-rank HPL run. A different node count
changes the process grid. For one or two nodes, use the shorter commands
below. The 16 large solves can exceed the batch limit on small allocations.

Slurm uses site account and QoS defaults. If needed, set `SBATCH_ACCOUNT`
and `SBATCH_QOS` privately. Set `SBATCH_PARTITION` for your site and
`ARM_PE` if you use an [activation script](../arm/target.sh).
The build uses Open MPI with PMIx, GNU binutils, OpenBLAS and a run-local Rust
installation. `SCALE_TLS` controls the multi-node UCX transport list
(default `self,sm,ib`). Keep job logs, binaries and paths private.

For an offline stage, set `BENCHMARK_ROOT` to a local suite clone containing
the pinned commit, `REFERENCE_ARCHIVES` to a directory with both official
tarballs, and `RUST_ARCHIVES` to a directory with the two files named in
[stage.sh](stage.sh). Use absolute paths.

## Shorter build and checks

Run from a fresh staging directory. Each command needs the previous build
steps to have succeeded.

```bash
set -e
for task in baseline tools direct source grammar self check; do
    sbatch --wait "hpc/scale/$task.sbatch"
done
```

- [baseline](baseline.sbatch) builds the original xhpl and 11 OSU programs.
- [tools](tools.sbatch) installs a private AArch64 Rust toolchain.
- [direct](direct.sbatch) builds the selector, checks 18 streams and links
  the version with local register allocation.
- [source](source.sbatch) builds the parser and driver, compiles the six
  benchmark roots from source and builds the Mid-to-C control.
- [grammar](grammar.sbatch) runs the parser on the original compiler
  sources from the fork checkout. It excludes symlinks and `tests/` directories.
- [self](self.sbatch) rebuilds the driver twice and compares output bytes.
- [check](check.sbatch) tests changes to a module, rejection of invalid
  syntax, selector bootstrap, binary hashes and the suite's MPI regressions.

## Individual measurements

After the builds, these examples exercise one smaller solve and the first
group of collectives. Choose an unused HPL tag for each attempt.

```bash
nodes=2
sbatch --wait -N "$nodes" --ntasks-per-node=32 -c2 hpc/scale/run.sbatch hpl --ppn 32 --quick --tag demo
sbatch --wait -N "$nodes" --ntasks-per-node=64 -c1 hpc/scale/run.sbatch mpi --ppn 64 --group basic
```

The large jobs use [solve.py](solve.py) and [mpi.py](mpi.py). The
`stability` group repeats just the barrier with 2,000 timed calls and
100 warmups, in a separate job. Each job writes
measurements to its own directory under `scale/data/`. For a partial run,
inspect those CSVs directly. The analyzer requires all four trials per
primary group. [payload.sbatch](payload.sbatch) takes the generation-two
driver path as its last argument. It compiles a separate [tag check](exchange.rt)
and collects only pass counts. See [run.sh](run.sh) for the complete sequence.

## Analyze a complete run

From the staged directory, use the Python standard library to check the
paired measurements and draw a chart from your own local data.

```bash
python3 -B hpc/scale/analyze.py scale/measurements
python3 -B hpc/scale/chart.py scale/measurements
```
