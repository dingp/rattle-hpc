#!/bin/bash
#SBATCH --time=00:25:00
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=128
#SBATCH --job-name=aarch64-check
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
mode=${1:-direct}
logs=$HPC_RUN/check-$SLURM_JOB_ID
mkdir "$logs"
csv="$DATA/check-$mode.csv"
echo 'variant,panel,solve,depth,strip,rows,targets,status' > "$csv"
pids=() files=() rows=() markers=()
start() {
    local label="$1-$2-$3-$4-${5:-0}-${6:-0}" smoke=
    local -a targets=(hpl)
    if [[ $1 != panel && $2 == blocked && $3 == scalar ]]; then
        smoke='smoke '
        targets+=(osu)
    fi
    (
        export RH_BIN="$HPC_RUN/apps/O3/$1" RH_PANEL=$2 RH_SOLVE=$3 RH_LOOKAHEAD=$4
        if [[ $1 == panel ]]; then
            export RH_BIN="$HPC_RUN/panel" RH_PANEL_STRIP=$5 RH_PANEL_ROWS=$6
        fi
        if [[ -n $smoke ]]; then
            for n in 1 2; do
                srun -N1 -n "$n" -c1 --cpu-bind=cores --exclusive "$RH_BIN/smoke" |
                    grep -Fx "CHECK ranks=$n status=PASS code=0"
            done
        fi
        python3 -B -u suite/tests/check.py "${targets[@]}"
    ) > "$logs/$label" 2>&1 &
    pids+=("$!")
    files+=("$logs/$label")
    rows+=("$1,$2,$3,$4,${5:-},${6:-},$smoke${targets[*]}")
    markers+=("REGRESSION PASS ${targets[*]}")
}
case $mode in
    direct) variants=(stack pinned) ;;
    local) variants=(local) ;;
    panel)
        variants=()
        for strip in 1 8 32; do
            for rows_limit in 0 4; do start panel blocked blas 1 "$strip" "$rows_limit"; done
        done
        ;;
    *) exit 2 ;;
esac
for v in "${variants[@]}"; do
    start "$v" blocked scalar 0
    start "$v" blocked blas 1
    start "$v" classic scalar 0
done
status=0
for i in "${!pids[@]}"; do
    if wait "${pids[i]}" && grep -Fxq "${markers[i]}" "${files[i]}"; then
        outcome=PASS
    else
        tail -20 "${files[i]}" >&2
        outcome=FAIL
        status=1
    fi
    echo "${rows[i]},$outcome" >> "$csv"
done
cat "$csv"
exit "$status"
