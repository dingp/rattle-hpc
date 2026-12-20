#!/bin/bash
#SBATCH --time=00:08:00
#SBATCH --job-name=arm-tags
#SBATCH --ntasks-per-node=64
#SBATCH --cpus-per-task=1
# SPDX-License-Identifier: Apache-2.0
# Build an independent tagged version with the twice-rebuilt driver. No timing data.
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
source "$W/hpc/native/activate.sh"
export UCX_TLS="${SCALE_TLS:-self,sm,ib}"
compiler=${1:?Pass the generation-two rattle-arm executable}
data=$SCALE/data/$SLURM_JOB_ID
dir=$SCALE/tags-$SLURM_JOB_ID
mkdir -p "$data" "$dir"
# Keep the benchmark's buffer setup, transfers and validation. Thread a
# phase into its byte pattern so even a one-byte transfer can be tested.
sed -e '/^fn pattern(/,/^}/d' -e '/^#\[unsafe(no_mangle)\]/d' \
    -e 's/^pub extern "C" fn rh_osu(/fn run_phase(phase: usize, /' \
    -e 's/^fn prepare(/fn prepare(phase: usize, /' -e 's/^fn valid(/fn valid(phase: usize, /' \
    -e 's/prepare(kind,/prepare(phase, kind,/' -e 's/valid(kind,/valid(phase, kind,/' \
    -e 's/pattern(/pattern(phase, /g' suite/src/osu.rt > "$dir/tags.rt"
cat hpc/scale/exchange.rt >> "$dir/tags.rt"
rattle-arm lower "$dir/tags.rt" "$dir/seed.rs"
"$compiler" lower "$dir/tags.rt" "$dir/second.rs"
cmp "$dir/seed.rs" "$dir/second.rs"
"$compiler" staticlib "$dir/tags.rt" "$dir/libtags.a"
mpicc "${common[@]}" -DTARGET_OSU suite/src/driver.c suite/src/bridge.c "$dir/libtags.a" \
    "${blas[@]}" -ldl -lm -o "$dir/tagged"
ranks=$((SLURM_JOB_NUM_NODES * 64))
echo 'mode,nodes,ranks,max_bytes,checks,status' > "$data/payload.csv"
for mode in gather scatter allgather alltoall; do
    log=$dir/$mode.log
    srun -N "$SLURM_JOB_NUM_NODES" -n "$ranks" --ntasks-per-node=64 -c1 --cpu-bind=cores \
        --distribution=block:block --kill-on-bad-exit=1 "$dir/tagged" "$mode" 1024 1 0 16 > "$log" 2>&1
    grep -Fx "CHECK ranks=$ranks status=PASS code=0" "$log"
    series=$(awk '/^OSU / {split($4,a,"="); print a[2]}' "$log" | paste -sd,)
    [[ $series == 1,2,4,8,16,32,64,128,256,512,1024,1,1,2,1 ]]
    echo "$mode,$SLURM_JOB_NUM_NODES,$ranks,1024,15,PASS" | tee -a "$data/payload.csv"
done
echo 'TAGGED PAYLOAD PASS'
