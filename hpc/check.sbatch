#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-check
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/bench.sh"
echo 'pair,variant,panel,solve,lookahead,targets,status' > "$DATA/checks.csv"
for variant in upstream zen3; do
    for params in "blocked scalar 0" "blocked blas 1" "classic scalar 0"; do
        read -r panel solver depth <<< "$params"
        pids=()
        for pair in O0-base O1-dev O2-dev O2-o3 O3-o3 lto-whole O3-base O3-dev O3-whole; do
            if [[ $params != 'blocked scalar 0' && $pair != O3-o3 ]]; then continue; fi
            (
                export RH_BIN="$HPC_RUN/apps/$pair/$variant" RH_SOLVE="$solver" RH_LOOKAHEAD="$depth" RH_PANEL="$panel"
                targets=hpl
                if [[ $params == 'blocked scalar 0' ]]; then targets='hpl osu'; fi
                python3 -B "$BENCHMARK_ROOT/tests/check.py" $targets
                echo "$pair,$variant,$panel,$solver,$depth,$targets,PASS" >> "$DATA/checks.csv"
            ) > "$HPC_RUN/check-$pair-$variant-$panel-$depth.log" 2>&1 &
            pids+=("$!")
        done
        ok=1
        for pid in "${pids[@]}"; do wait "$pid" || ok=0; done
        if [[ $ok != 1 ]]; then tail -n 5 "$HPC_RUN"/check-*.log; exit 1; fi
    done
done
cat "$DATA/checks.csv"
