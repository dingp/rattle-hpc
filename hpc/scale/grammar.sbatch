#!/bin/bash
#SBATCH --time=00:04:00
#SBATCH --job-name=arm-grammar
#SBATCH --nodes=1
#SBATCH --ntasks=1
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
source "$W/hpc/native/activate.sh"
dest="$SCALE/data/$SLURM_JOB_ID"
mkdir -p "$dest"
work=$(mktemp -d /tmp/arm-grammar.XXXXXXXX)
tar -C "$work" -xzf "$W/grammar.tar.gz"
cd "$work"
python3 -B "$W/hpc/scale/grammar.py" "$dest/grammar.csv"
