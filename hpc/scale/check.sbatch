#!/bin/bash
#SBATCH --time=00:18:00
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=64
#SBATCH --job-name=arm-check
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
export DATA="$SCALE/data/$SLURM_JOB_ID"
mkdir -p "$DATA"
dir=$SCALE/compiler
work=$(mktemp -d /tmp/arm-check.XXXXXXXX)
rustc --edition=2024 --test "$dir/lib.rs" -o "$work/parser-tests"
"$work/parser-tests"
python3 -B hpc/native/bootstrap.py "$dir/rattle-arm" "$SCALE/rebuilt"
cp "$SCALE/rebuilt/bootstrap.csv" "$DATA/"
file "$SCALE/rebuilt/rattle-mid" "$dir/rattle-arm"
# Require the executable to track changes to a freshly written .rt module.
printf '%s\n' '#![dialect(Rust)]' 'mod inner;' 'fn main() { println!("{}", inner::answer()); }' > "$work/example.rt"
for value in 41 43; do
    echo "pub fn answer() -> usize { $value }" > "$work/inner.rt"
    "$dir/rattle-arm" exe "$work/example.rt" "$work/bin"
    test "$("$work/bin")" = "$value"
done
echo 'pub fn answer() -> usize { let x = ; }' > "$work/inner.rt"
if "$dir/rattle-arm" exe "$work/example.rt" "$work/bad" 2> "$work/error"; then exit 1; fi
grep -F 'ExpectedExpression' "$work/error"
echo 'NATIVE SOURCE TEST PASS'
(
    cd "$SCALE"
    echo 'program,sha256'
    for name in compiler/rattle-arm compiler/rattle-parse mid-compiler/rattle-mid rebuilt/rattle-mid \
                apps/reference/xhpl apps/reference/osu_* apps/{dialect,grace,local}/{smoke,hpl,osu,extra,panel,probe}; do
        hash=$(sha256sum "$name")
        echo "$name,${hash%% *}"
    done
) > "$DATA/builds.csv"
for v in reference grace local dialect; do (cd "$SCALE/apps/$v"; sha256sum -c binaries.sha256); done
# The three jobs below have at most 10 ranks with two cores per rank each.
pids=()
for v in grace local dialect; do
    (
        export RH_BIN="$SCALE/apps/$v" RH_PANEL=blocked RH_SOLVE=blas RH_LOOKAHEAD=1
        for n in 1 2; do
            srun -N1 -n "$n" -c1 --exclusive --cpu-bind=cores "$RH_BIN/smoke" | grep -Fx "CHECK ranks=$n status=PASS code=0"
        done
        python3 -B -u suite/tests/check.py hpl osu
    ) > "$SCALE/check-$SLURM_JOB_ID-$v.log" 2>&1 &
    pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do wait "$pid" || status=1; done
if (( status )); then tail -n 12 "$SCALE/check-$SLURM_JOB_ID-"*.log >&2; exit 1; fi
python3 -B hpc/scale/validation.py
echo 'NATIVE CHECKS PASS'
