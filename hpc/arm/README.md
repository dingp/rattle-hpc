# Rattle Mid on Arm

The [compiler hook](hooks.rt) exports optimized Rattle Mid before x86
instruction selection. [emit.py](emit.py) translates the reachable operations
to GNU C. [ops.py](ops.py) implements word operations, memory accesses,
floating point and control flow. [convert.py](convert.py) can replace a
specific unsigned conversion sequence. See the [experiment design](PLAN.md),
[direct selector](../aarch64/README.md) and [native driver](../native/README.md).

## Export the compiler inputs on x86-64

Generated graphs and assembly are local build inputs. Follow the
[host setup](../README.md#reproduce-on-the-cluster) through the prepare
and build jobs for `inputs.tar` and `upstream.tar`. Keep `BENCHMARK_ROOT`,
`HPC_RUN`, `SEED`, `CPU_ACCOUNT` and `CPU_QOS` set in the submitting shell.
Use the pinned suite revision and replace the scheduler placeholders
locally. Run the following commands at the root of this fork.

```bash
set -euo pipefail
submit_export() {
    sbatch --parsable --wait --account="$CPU_ACCOUNT" --qos="$CPU_QOS" \
        --output="$HPC_RUN/export-%j.log" "$@"
}
unset HOST_ROUND
job=$(submit_export hpc/arm/export.sbatch)
export HOST_ROUND="$HPC_RUN/arm-${job%%;*}"
bash hpc/arm/prepare-inputs.sh mid "$HOST_ROUND"
```

The input preparation checks the six exported graphs against
[inputs.sha256](inputs.sha256). It rejects unfamiliar graphs. Changes to
the compiler, source or source paths may change the graphs and require a
new ABI and operation review. The GCC path needs only the Mid step.

For the [direct backend](../aarch64/README.md) and [scale tests](../scale/README.md),
also export assembly. For the panel and GPU experiments build the variant
inputs with the original Mid exporter first.

```bash
job=$(submit_export hpc/aarch64/variants.sbatch)
bash hpc/arm/prepare-inputs.sh variants "$HPC_RUN/variants-${job%%;*}"
unset HOST_ROUND
job=$(submit_export hpc/arm/export.sbatch direct)
bash hpc/arm/prepare-inputs.sh direct "$HPC_RUN/arm-${job%%;*}"
```

To check a compiler rebuild, export `HOST_ROUND` pointing at the previous
export of the **same mode** and run that export again. The batch script
compares both the compiler and its output. If the Arm machine uses a
separate checkout, transfer `hpc/arm/graphs/` and, as applicable,
`hpc/aarch64/assembly/` and `hpc/aarch64/graphs/` privately into that
checkout. Git ignores these directories.

## Stage the GCC path on Arm

Use a new shared directory visible to the Arm compute nodes. Configure
MPI, GCC, pkg-config and OpenBLAS in the batch environment. [target.sh](target.sh)
can optionally source `$ARM_PE/bin/activate.sh`. The scheduler uses site defaults
or your private `SBATCH_ACCOUNT`, `SBATCH_QOS` and `SBATCH_PARTITION` settings.
The scripts target Neoverse V2 and Open MPI with PMIx. Adjust architecture
flags and transports for your installation.

```bash
work="$HOME/rattle-arm-run"
bash hpc/arm/stage.sh "$work"
cd "$work"
bash hpc/arm/run.sh
```

The staging script fetches the [benchmark suite](https://github.com/dingp/rattle-hpl-osu/tree/d91cb870694aa6e5b2aa913a13c3b4174a486ae1)
and both official packages. For local inputs, set `BENCHMARK_ROOT` to a
suite clone and `REFERENCE_ARCHIVES` to a directory with both tarballs.
The full launcher includes a GPU pilot. For CPU builds alone, submit
`hpc/arm/reference.sbatch`, `hpc/arm/build.sbatch` and
`hpc/arm/check.sbatch` in that order with `sbatch --wait`.
Analyze a complete run with `python3 -B hpc/arm/analyze.py data`
from the staged directory. Store measurements and job logs privately.

## Assumptions

Only the six pinned scalar roots are supported. The translator assumes
64-bit little-endian layouts, binary floating point, nearest-even rounding
and valid memory accesses. It rejects unsupported reachable instructions.
Panic paths trap. These experimental paths are outside the proof chain.
Use trusted inputs only.
