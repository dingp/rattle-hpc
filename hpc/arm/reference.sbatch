#!/bin/bash
#SBATCH --time=00:25:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=64
#SBATCH --job-name=arm-ref
# SPDX-License-Identifier: Apache-2.0
# Build unmodified Netlib HPL 2.3 and OSU Micro-Benchmarks 7.5.3.
set -euo pipefail
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
cd "$BENCHMARK_ROOT"
bash fetch-reference.sh --check
blas_flags=$(pkg-config --cflags --libs openblas)
read -r -a blas <<< "$blas_flags"
work=$(mktemp -d /tmp/arm-ref.XXXXXXXX)
logs="$W/reference-logs"
mkdir -p "$logs" build/levels

build_reference() {
    local level=$1 out="$BENCHMARK_ROOT/build/levels/ref-$1" family name
    local -a flags targets
    if [[ $level == lto ]]; then
        flags=(-O3 -flto)
    else
        flags=("-$level")
    fi
    flags+=(-mcpu=neoverse-v2 -ffp-contract=off)
    echo "Building $level with ${flags[*]}"
    mkdir -p "$out" "$work/$level"
    tar -C "$work/$level" -xzf .deps/hpl-2.3.tar.gz
    tar -C "$work/$level" -xzf .deps/osu-micro-benchmarks-7.5.3.tar.gz

    cd "$work/$level/hpl-2.3"
    mpicc -std=gnu11 "${flags[@]}" -Iinclude -DAdd_ -DF77_INTEGER=int -DStringSunStyle \
        src/*/*.c testing/*/*.c "${blas[@]}" -lm -o "$out/xhpl"
    # Reuse the suite's single-case template, including the row numbers its driver edits.
    awk '
        /^cat > .*HPL\.dat.*<<.*DATA/ { body = 1; next }
        body && /^DATA$/ { done = 1; exit }
        body { print }
        END { if (!done) exit 1 }
    ' "$BENCHMARK_ROOT/build-reference.sh" > "$out/HPL.dat"

    cd "$work/$level/osu-micro-benchmarks-7.5.3"
    ./configure CC=mpicc CXX=mpicxx CFLAGS="-std=gnu11 ${flags[*]}" CXXFLAGS="${flags[*]}"
    for family in pt2pt/standard collective/blocking collective/non_blocking one-sided; do
        case $family in
            pt2pt/standard) targets=(osu_{latency,bw,bibw,multi_lat}) ;;
            collective/blocking)
                targets=(osu_{barrier,bcast,allreduce,gather,allgather,scatter,alltoall,reduce}) ;;
            collective/non_blocking) targets=(osu_{ibcast,iallreduce}) ;;
            one-sided) targets=(osu_{put_latency,get_latency}) ;;
        esac
        make -C "c/mpi/$family" -j12 "${targets[@]}"
        for name in "${targets[@]}"; do cp "c/mpi/$family/$name" "$out/"; done
    done
    cd "$out"
    local -a binaries=(osu_*)
    [[ ${#binaries[@]} == 16 && -x xhpl && -s HPL.dat ]]
    sha256sum xhpl HPL.dat "${binaries[@]}" > binaries.sha256
    sha256sum --check binaries.sha256
}

levels=(O0 O1 O2 O3 lto)
declare -A pids
for level in "${levels[@]}"; do
    build_reference "$level" > "$logs/$level.log" 2>&1 &
    pids[$level]=$!
done
status=0
for level in "${levels[@]}"; do
    if wait "${pids[$level]}"; then
        echo "Reference $level PASS"
    else
        echo "Reference $level FAILED" >&2
        tail -n 20 "$logs/$level.log" >&2
        status=1
    fi
done
if (( status )); then exit "$status"; fi
ln -sT levels/ref-O3 "$BENCHMARK_ROOT/build/extra-reference"
