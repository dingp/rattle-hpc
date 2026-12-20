#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=128
#SBATCH --job-name=arm-check
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
[[ $SLURM_JOB_NUM_NODES == 1 ]]
unset RH_PROFILE RH_DUMP_SOLUTION RH_NETLIB_FIXTURE
logs="$W/check-logs"
mkdir -p "$logs"
csv="$DATA/checks.csv"
if [[ ${1:-} == convert ]]; then
    csv="$DATA/checks-convert.csv"
    fixture=$(mktemp -d /tmp/arm-matrix.XXXXXXXX)
    bash suite/fetch-reference.sh --check
    tar -C "$fixture" -xzf suite/.deps/hpl-2.3.tar.gz hpl-2.3/include hpl-2.3/testing/matgen
    mpicc -std=gnu11 -O2 -mcpu=neoverse-v2 -ffp-contract=off -I"$fixture/hpl-2.3/include" \
        -DAdd_ -DF77_INTEGER=int -DStringSunStyle suite/tests/netlib-matrix.c \
        "$fixture"/hpl-2.3/testing/matgen/*.c -o "$fixture/netlib-matrix"
    export RH_NETLIB_FIXTURE="$fixture/netlib-matrix"
fi
echo 'pair,variant,panel,solve,lookahead,targets,status' > "$csv"
status=0
pids=() files=() rows=() markers=()

collect_checks() {
    local i outcome
    for i in "${!pids[@]}"; do
        if wait "${pids[i]}" && grep -Fxq "${markers[i]}" "${files[i]}"; then
            outcome=PASS
        else
            outcome=FAIL
            status=1
            echo "Failed ${rows[i]}" >&2
            tail -n 20 "${files[i]}" >&2
        fi
        echo "${rows[i]},$outcome" >> "$csv"
    done
    pids=() files=() rows=() markers=()
}

start_checks() {
    local pair=$1 variant=$2 panel=$3 solver=$4 depth=$5
    local file="$logs/$pair-$variant-$panel-$solver-$depth.log" smoke=
    local -a targets=(hpl)
    if [[ $panel == blocked && $solver == scalar && $depth == 0 ]]; then
        smoke='smoke '
        targets+=(osu)
    fi
    (
        export RH_BIN="$W/apps/$pair/$variant" RH_PANEL="$panel" RH_SOLVE="$solver" RH_LOOKAHEAD="$depth"
        if [[ -n $smoke ]]; then
            for ranks in 1 2; do
                srun -N1 -n "$ranks" -c1 --cpu-bind=cores --exclusive "$RH_BIN/smoke" |
                    awk -v expected="CHECK ranks=$ranks status=PASS code=0" '
                        { print }
                        $0 == expected { passed++ }
                        END { exit (passed != 1) }
                    '
            done
        fi
        python3 -B -u "$BENCHMARK_ROOT/tests/check.py" "${targets[@]}"
    ) > "$file" 2>&1 &
    pids+=("$!")
    files+=("$file")
    rows+=("$pair,$variant,$panel,$solver,$depth,$smoke${targets[*]}")
    markers+=("REGRESSION PASS ${targets[*]}")
    # check.py launches one exclusive step at a time, up to 10 ranks with -c2.
    if (( ${#pids[@]} == 6 )); then collect_checks; fi
}

if [[ ${1:-} == convert ]]; then
    start_checks O3 convert blocked scalar 0
    start_checks O3 convert blocked blas 1
    start_checks O3 convert classic scalar 0
    collect_checks
    cat "$csv"
    exit "$status"
fi
for variant in generic grace; do
    for pair in O0 O1 O2 O3 lto; do
        start_checks "$pair" "$variant" blocked scalar 0
    done
done
for variant in nosve novec; do
    start_checks O3 "$variant" blocked scalar 0
done
for variant in generic grace nosve novec; do
    start_checks O3 "$variant" blocked blas 1
    start_checks O3 "$variant" classic scalar 0
done
collect_checks
cat "$DATA/checks.csv"
exit "$status"
