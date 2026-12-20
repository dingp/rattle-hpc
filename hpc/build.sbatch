#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-build
# SPDX-License-Identifier: Apache-2.0
# Build two compilers from the same seed, profile, host image and sources.
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
: "${SEED:?Set SEED to the absolute path to the pinned compiler}"
echo "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  $SEED" | sha256sum --check
ulimit -s 65536
work=$(mktemp -d /tmp/rattle-build.XXXXXXXX)
git archive "$base" | tar -xf - -C "$work"
cd "$work/rattle"
source bootstrap/steps.sh
tar -xf "$HPC_RUN/inputs.tar"
mkdir -p build/stage2 "$HPC_RUN/bin"
for crate in $(crates compiler/cli/rattle); do
    echo "$(name "$crate") $(root "$crate")" $(for d in $(dependencies "$crate"); do name "$d"; done)
done > build/graph
compile_release() {
    python3 -B "$SLURM_SUBMIT_DIR/hpc/compile.py" "$@"
    source_step "$SEED" build/stage2 compiler/antt shims
    step "$SEED" build/stage2 rattle imports build/stage2/*.object
}
install_release() {
    local variant=$1
    link "$SEED" build/stage2 rattle --image "$image" --threads 8
    install -m 700 build/stage2/rattle "$HPC_RUN/bin/$variant"
    cp build/compiler/cli/source-hash/src/lib.rt "$HPC_RUN/bin/$variant.source"
    sha256sum "$HPC_RUN/bin/$variant"
    date -u
}
date -u
compile_release
build_image
install_release upstream
tar -cf "$HPC_RUN/upstream.tar.tmp" build/stage2 "$image"
mv "$HPC_RUN/upstream.tar.tmp" "$HPC_RUN/upstream.tar"
cp build/stage2/rattle.imports build/original.imports
cp build/stage2/antt.shims build/original.shims
sed 's/^const ZEN3: bool = false;$/const ZEN3: bool = true;/' "$SLURM_SUBMIT_DIR/rattle/$gain" > "$gain"
grep -qx 'const ZEN3: bool = true;' "$gain"
hash_compiler | compiler/cli/source-hash/quote.sh > build/compiler/cli/source-hash/src/lib.rt
compile_release vector compiler_source
cmp build/original.imports build/stage2/rattle.imports
cmp build/original.shims build/stage2/antt.shims
install_release zen3
