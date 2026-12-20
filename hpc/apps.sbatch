#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-apps
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/bench.sh"
source hpc/env.sh
[[ $(git -C "$BENCHMARK_ROOT/.deps/rattle" rev-parse HEAD) == "$base" ]]
: "${SEED:?}"
module -t list
cc --version
lscpu | grep 'Model name'
for variant in upstream zen3 seed; do
    compiler="$HPC_RUN/bin/$variant"
    if [[ $variant == seed ]]; then compiler=$SEED; fi
    [[ -x "$compiler" ]]
    pids=()
    for pair in O0-base O1-dev O2-dev O2-o3 O3-o3 lto-whole O3-base O3-dev O3-whole; do
        dest="$HPC_RUN/apps/$pair/$variant"
        (
            export RATTLE="$compiler" OPT_LEVEL="${pair%%-*}" PRESET="${pair#*-}" BUILD_DIR="$dest"
            bash "$BENCHMARK_ROOT/build.sh" hpl osu extra
            if [[ $pair == O3-o3 ]]; then
                bash hpc/probe/build.sh "$compiler" "$dest"
                "$dest/probe" > "$dest/check.csv"
            fi
        ) > "$HPC_RUN/$pair-$variant.log" 2>&1 &
        pids+=("$!")
    done
    ok=1
    for pid in "${pids[@]}"; do wait "$pid" || ok=0; done
    if [[ $ok != 1 ]]; then tail -n 10 "$HPC_RUN"/*-"$variant".log; exit 1; fi
    echo "Built $variant"
    ln -s "O3-o3/$variant" "$HPC_RUN/apps/$variant"
done
python3 -B hpc/codegen.py
