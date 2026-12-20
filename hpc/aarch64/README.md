# Direct AArch64 code generation

The [selector](a64.rt) emits scalar AArch64 instructions from Rattle Mid.
It supports stack, pinned and local register allocation. The [ABI generator](abi.py)
binds the selected roots to C interfaces. [package.py](package.py) separates
the assembly streams and compares their Mid input to the checked graph.
The panel and GPU variants use the [Mid-to-C path](../arm/README.md) to
isolate application changes.

## Prepare the inputs

Use the [host export instructions](../arm/README.md) for the Mid, direct
and variant exports. Keep the generated inputs local. At the fork root,
check the selector rewrites and stage a new shared directory.

```bash
python3 -B hpc/aarch64/test_allocator.py
work="$HOME/rattle-direct-run"
bash hpc/arm/stage.sh "$work"
cp -R hpc/aarch64 "$work/hpc/"
cd "$work"
bash hpc/aarch64/run.sh
```

The [launcher](run.sh) submits CPU and GPU jobs. Set Slurm defaults for
your own site before launching. The GPU scripts need CUDA, an accelerator
compatible with the selected architecture and GPU-aware MPI. Set `ARM_PE`
if your toolchain requires an activation script. See [target.sh](../arm/target.sh).
To inspect your own measurements in the staged directory, run

```bash
python3 -B hpc/aarch64/analyze.py next/data
python3 -B hpc/aarch64/chart.py next/data
```

The [panel adapter](tuning.c) reads `RH_PANEL_STRIP`, `RH_PANEL_ROWS` and
`RH_PANEL_WIDTH`. Zero rows or width disables the gathered pivot path.
The [GPU adapter](gpu.cu) expects a 2 × 1 grid, blocked panels and depth zero.

## Coverage

The six supported scalar roots assume a specific calling convention,
layout and set of imports. Panic paths trap. GNU as and the linker handle
relocations and ELF output. The experiment has no general SIMD allocator,
exception unwinder or complete target runtime. These paths are outside
Rattle's verification chain. Use trusted inputs only.
