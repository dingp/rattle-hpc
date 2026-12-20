#!/bin/bash
#SBATCH --time=00:18:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=48
#SBATCH --job-name=arm-baseline
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
uname -m
for tool in gcc g++ rustc cargo clang qemu-x86_64; do
    command -v "$tool" && "$tool" --version | sed -n '1p' || true
done
module -t avail rust 2>&1 | head -10 || true
echo "system packages"
rpm -qa | grep -E '^rust|^cargo|qemu-user' || true
df -h /tmp
work=$(mktemp -d /tmp/scale-reference.XXXXXXXX)
cd "$BENCHMARK_ROOT"
bash fetch-reference.sh --check
out=$SCALE/apps/reference
mkdir -p "$out"
tar -C "$work" -xzf .deps/hpl-2.3.tar.gz
tar -C "$work" -xzf .deps/osu-micro-benchmarks-7.5.3.tar.gz
cd "$work/hpl-2.3"
mpicc "${common[@]}" -Iinclude -DAdd_ -DF77_INTEGER=int -DStringSunStyle \
    src/*/*.c testing/*/*.c "${blas[@]}" -lm -o "$out/xhpl"
# Extract the same pinned template used by hpc/arm/reference.sbatch.
awk '
    /^cat > .*HPL\.dat.*<<.*DATA/ { body = 1; next }
    body && /^DATA$/ { done = 1; exit }
    body { print }
    END { if (!done) exit 1 }
' "$BENCHMARK_ROOT/build-reference.sh" > "$out/HPL.dat"
cd "$work/osu-micro-benchmarks-7.5.3"
flags="-std=gnu11 -O3 -mcpu=neoverse-v2 -ffp-contract=off"
./configure CC=mpicc CXX=mpicxx CFLAGS="$flags" CXXFLAGS="${flags#* }" > configure.log
for family in pt2pt/standard collective/blocking; do
    case $family in
        pt2pt/standard) targets=(osu_{latency,bw,bibw}) ;;
        collective/blocking) targets=(osu_{barrier,bcast,allreduce,gather,allgather,scatter,alltoall,reduce}) ;;
    esac
    make -C "c/mpi/$family" -j16 "${targets[@]}" > build.log
    for name in "${targets[@]}"; do cp "c/mpi/$family/$name" "$out/"; done
done
cd "$out"
sha256sum xhpl osu_* HPL.dat > binaries.sha256
sha256sum --check binaries.sha256
file xhpl osu_latency
echo "BASELINES PASS"
