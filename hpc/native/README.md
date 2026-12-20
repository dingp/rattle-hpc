# Native Rattle tools for Grace

[Arm run guide](../scale/README.md) · [Compiler inputs](../arm/README.md)

Two programs run on AArch64 Linux. They start at different stages of compilation.

| Program | Input | Output |
|---|---|---|
| `rattle-arm` | Rust-compatible Rattle source with `#![dialect(Rust)]` | Rust source, a static library or an executable |
| `rattle-mid` | One of six locally exported optimized Rattle Mid graphs | AArch64 assembly |

The source driver delegates type checking, borrow checking, optimization
and code generation to rustc/LLVM. The selector uses graphs previously
produced by the full Rattle compiler on x86-64. **There is no native
source-to-Mid pipeline in this experiment.**

## Build and run

In a staged directory with completed builds, use the following commands
inside a Grace compute allocation. [activate.sh](activate.sh) sets the paths
for the local drivers, pinned rustc and benchmark suite in the current shell.

```bash
source hpc/native/activate.sh
rattle-arm staticlib suite/src/osu.rt libosu.a
rattle-mid osu mid/osu.mid local > osu.s
```

### Build from scratch

Start in the directory prepared by [stage.sh](../scale/stage.sh).
On Arm, use a compute allocation after [tools.sbatch](../scale/tools.sbatch)
installs Rust. The build scripts use Rust 1.92.0 with its standard
library, a C linker, Python 3, Bash, sed and GNU `sha256sum`. For another
installation, put rustc on `PATH` or set `RUSTC` to its absolute path.

```bash
set -euo pipefail
export PATH="$PWD/toolchain/bin:$PATH"
export BENCHMARK_ROOT="$PWD/suite"
out="$PWD/native-build"
bash hpc/native/build.sh "$out"
"$out/rattle-parse" --tree suite/src/smoke.rt
"$out/rattle-arm" lower suite/src/hpl.rt "$out/hpl.rs"
"$out/rattle-arm" staticlib suite/src/hpl.rt "$out/libhpl.a"
python3 -B hpc/native/selector.py "$out/mid"
"$out/mid/rattle-mid" hpl mid/hpl.mid local > "$out/hpl.s"
```

Use `rattle-arm exe FILE.rt OUTPUT` for a standalone program with a
`main` function. HPL and OSU expose C entry points. The
[source build](../scale/source.sbatch) and [assembly build](../scale/direct.sbatch)
show how to link the benchmark drivers, MPI and OpenBLAS.

## Rebuild through the source driver

```bash
python3 -B hpc/native/selfbuild.py "$out/rattle-arm" "$out/self"
cmp "$out/self/rattle-arm-1" "$out/self/rattle-arm-2"
python3 -B hpc/native/bootstrap.py "$out/self/rattle-arm-2" "$out/rebuilt"
```

The [self-build job](../scale/self.sbatch) compares successive driver
binaries, lowered code and benchmark libraries. The [bootstrap check](bootstrap.py)
rebuilds the selector and compares its assembly with the host export
for each supported program and allocation mode. Keep the reports in
your local run directory.

## Scope and trust

- [syntax.py](syntax.py) adapts 51 upstream grammar modules for Rust by
  removing proof annotations. [syntax.rs](syntax.rs) supplies scalar byte
  comparisons and parses function bodies. [driver.rs](driver.rs) follows
  file-level `mod name;` declarations recursively through `.rt` files
  to depth 32. It skips external module resolution inside inline module
  bodies and macros. Rustc handles macro expansion.
- The seed uses Rust 2024. The driver invokes rustc with Rust 2021,
  optimization level 3, native CPU targeting, overflow checks and panic
  abort. [selfbuild.py](selfbuild.py) rewrites four let chains for 2021.
  Edition and language semantics can differ from [Rattle's Rust dialect](../../rattle/tests/dialect/README.md).
- [selector.py](selector.py) generates the interface bindings and graph
  manifest. The [reader](selector.rs) checks each input digest and reconstructs
  only the fields the scalar selector uses. New sources require fresh Mid
  exports and review of the supported operations and interfaces.
- The rebuild covers this driver and selector. The upstream compiler,
  runtime and AnTT prover remain outside it. Matching bytes establish
  reproducibility for the tested inputs. No proof covers these builds.
