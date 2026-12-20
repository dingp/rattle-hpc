#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-mid
# SPDX-License-Identifier: Apache-2.0
# Build an x86 host tool that exports Rattle's whole-program Mid graphs.
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
if [[ -n ${HOST_ROUND:-} ]]; then
    export SEED="$HOST_ROUND/arm-host"
else
    echo "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  $SEED" | sha256sum --check
fi
ulimit -s 65536
work=$(mktemp -d /tmp/rattle-export.XXXXXXXX)
git archive "$base" | tar -xf - -C "$work"
cd "$work/rattle"
source bootstrap/steps.sh
tar -xf "$HPC_RUN/inputs.tar"
tar -xf "$HPC_RUN/upstream.tar" "$image" build/stage2/antt.shims build/stage2/rattle.imports
mv build/stage2/antt.shims build/original.shims
mv build/stage2/rattle.imports build/original.imports
cp "$SLURM_SUBMIT_DIR/hpc/arm/hooks.rt" compiler/backend/hooks/src/lib.rt
if [[ ${1:-mid} == direct ]]; then
    direct="$SLURM_SUBMIT_DIR/hpc/aarch64"
    hooks=compiler/backend/hooks/src
    mkdir -p "$hooks/a64"
    cp "$direct/a64.rt" "$hooks/"
    cp "$direct/"{select,branch}.rt "$hooks/a64/"
    python3 -B "$direct/abi.py" > "$hooks/a64/abi.rt"
    sed -i '/^use base::/i mod a64;' "$hooks/lib.rt"
    sed -i '/^    send(\&text);/i\    a64::append(\&mut text, g, id);' "$hooks/lib.rt"
fi
sed '/wide_low\|x64_asm\|x64_assemble\|wide_x64_low\|inst:x64\|frame_records/d' \
    tools/frames/hooks/BUILD.bazel > compiler/backend/hooks/BUILD.bazel
hash_compiler | compiler/cli/source-hash/quote.sh > build/compiler/cli/source-hash/src/lib.rt
for crate in $(crates compiler/cli/rattle); do
    echo "$(name "$crate") $(root "$crate")" $(for d in $(dependencies "$crate"); do name "$d"; done)
done > build/graph
python3 -B "$SLURM_SUBMIT_DIR/hpc/compile.py"
source_step "$SEED" build/stage2 compiler/antt shims
step "$SEED" build/stage2 rattle imports build/stage2/*.object
cmp build/original.imports build/stage2/rattle.imports
cmp build/original.shims build/stage2/antt.shims
link "$SEED" build/stage2 rattle --image "$image" --threads 8
out="$HPC_RUN/arm-$SLURM_JOB_ID"
mkdir "$out"
compiler="$out/arm-host"
install -m 700 build/stage2/rattle "$compiler"
for phase in interface codegen-interface bodies; do
    "$compiler" "$phase" --library-crates core --crate-name core --output "$out/core.$phase" library/core/src/lib.rt
done
for name in smoke probe panel hpl osu extra; do
    case "$name" in
        probe|panel) src="$SLURM_SUBMIT_DIR/hpc/probe" ;;
        *) src="$BENCHMARK_ROOT/src" ;;
    esac
    "$compiler" bodies --library-crates core --crate-name "$name" --output "$out/$name.bodies" \
        --interface "$out/core.interface" --codegen-interface "$out/core.codegen-interface" "$src/$name.rt"
    "$compiler" object --threads 1 -O3 --whole-program --library-crates core --crate-name "$name" \
        --output "$out/$name.object" "$out/$name.bodies" "$out/core.bodies" > "$out/$name.mid"
    wc -l "$out/$name.mid"
    grep -q '^func ' "$out/$name.mid"
done
if [[ -n ${HOST_ROUND:-} ]]; then
    cmp "$compiler" "$HOST_ROUND/arm-host"
    for file in "$out"/*.mid; do cmp "$file" "$HOST_ROUND/${file##*/}"; done
    echo 'SELF-HOST AND GRAPH COMPARISON PASS'
fi
if [[ ${1:-mid} == direct ]]; then
    python3 -B "$direct/package.py" "$out"
fi
echo 'EXPORT PASS'
