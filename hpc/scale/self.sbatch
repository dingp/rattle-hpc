#!/bin/bash
#SBATCH --time=00:15:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --job-name=arm-self
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
export DATA="$SCALE/data/$SLURM_JOB_ID"
mkdir -p "$DATA"
dest="$SCALE/self-$SLURM_JOB_ID"
python3 -B hpc/native/selfbuild.py "$SCALE/compiler/rattle-arm" "$dest"
cmp "$dest/rattle-arm-1" "$dest/rattle-arm-2"
file "$dest/rattle-arm-2"
cp "$dest/selfbuild.csv" "$DATA/"
# Link the fixed point back to the objects timed in the scale job.
for name in smoke probe panel hpl osu extra; do
    lib="lib$name.a"
    digest=$(awk -F, -v file="$lib" '$1 == file {print $3}' "$DATA/selfbuild.csv")
    echo "$digest  $SCALE/apps/dialect/$lib" | sha256sum -c -
done
python3 -B hpc/native/bootstrap.py "$dest/rattle-arm-2" "$dest/selector"
cp "$dest/selector/bootstrap.csv" "$DATA/second-selector.csv"
echo "SELF BUILD PASS"
