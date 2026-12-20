#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-selfhost
# SPDX-License-Identifier: Apache-2.0
# Rebuild every crate with the candidate itself, using the same foreign image.
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
ulimit -s 65536
work=$(mktemp -d /tmp/rattle-selfhost.XXXXXXXX)
git archive "$base" | tar -xf - -C "$work"
cd "$work/rattle"
source bootstrap/steps.sh
tar -xf "$HPC_RUN/inputs.tar"
tar -xf "$HPC_RUN/upstream.tar" "$image" build/stage2/antt.shims build/stage2/rattle.imports
mv build/stage2/antt.shims build/original.shims
mv build/stage2/rattle.imports build/original.imports
sed 's/^const ZEN3: bool = false;$/const ZEN3: bool = true;/' "$SLURM_SUBMIT_DIR/rattle/$gain" > "$gain"
grep -qx 'const ZEN3: bool = true;' "$gain"
hash_compiler | compiler/cli/source-hash/quote.sh > build/compiler/cli/source-hash/src/lib.rt
cmp "$HPC_RUN/bin/zen3.source" build/compiler/cli/source-hash/src/lib.rt
for crate in $(crates compiler/cli/rattle); do
    echo "$(name "$crate") $(root "$crate")" $(for d in $(dependencies "$crate"); do name "$d"; done)
done > build/graph
mkdir -p "$HPC_RUN/data"
export SEED="$HPC_RUN/bin/zen3"
for round in 1 2; do
    python3 -B "$SLURM_SUBMIT_DIR/hpc/compile.py"
    source_step "$SEED" build/stage2 compiler/antt shims
    step "$SEED" build/stage2 rattle imports build/stage2/*.object
    cmp build/original.imports build/stage2/rattle.imports
    cmp build/original.shims build/stage2/antt.shims
    link "$SEED" build/stage2 rattle --image "$image" --threads 8
    install -m 700 build/stage2/rattle "$HPC_RUN/bin/round$round"
    export SEED="$HPC_RUN/bin/round$round"
done
(
    cd "$HPC_RUN/bin"
    sha256sum zen3 round1 round2 | tee "$HPC_RUN/data/selfhost.sha256"
    cmp round1 round2
)
echo 'SELF-HOST PASS'
