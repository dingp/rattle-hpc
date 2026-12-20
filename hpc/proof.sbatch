#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=100
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-vector-proof
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
: "${SEED:?Set SEED to the absolute path of the pinned Rattle binary}"
[[ $SEED = /* && -x $SEED ]] || exit 2
ulimit -s 65536
stage=$(mktemp -d /tmp/rattle-proof.XXXXXXXX)
result="$HPC_RUN/vector-proof-$SLURM_JOB_ID"
mkdir -p "$HPC_RUN"
mkdir "$result"
cp "$SEED" "$stage/seed"
cp hpc/check_vector.py "$stage/"
git archive "$base" | tar -xf - -C "$stage"
vector=compiler/backend/codegen/optimizing/passes/vector
files=("$gain" "$vector/proofs/Invariants.antt" "$vector/proofs/Invariants/Wide/Gain.antt")
for file in "${files[@]}"; do
    cp "rattle/$file" "$stage/rattle/$file"
done
cd "$stage"
echo 'f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  seed' | sha256sum --check
runner=$(sha256sum check_vector.py | cut -d' ' -f1)
cd rattle
[[ $(grep -Fxc 'const ZEN3: bool = false;' "$gain") == 1 ]]
case ${1:-zen3} in
    zen3) sed -i 's/^const ZEN3: bool = false;$/const ZEN3: bool = true;/' "$gain" ;;
    generic) ;;
    *) exit 2 ;;
esac
{
    echo "base=$base"
    sha256sum ../seed ../check_vector.py "${files[@]}"
} | tee "$result/sources.txt"
source bootstrap/steps.sh
write_call_table build/call-table/src
export GLIBC_TUNABLES=glibc.malloc.top_pad=67108864:glibc.malloc.hugetlb=1:glibc.malloc.tcache_count=1000
# Only the unmodified dependency closure is reusable. Keep this cache private.
cache="$HPC_RUN/vector-deps-$base-$runner.tar"
date -u
python3 -Bu ../check_vector.py "$cache" 2>&1 | tee "$result/check.log"
cp build/checked/vector.{theorem,typing} "$result/"
date -u
