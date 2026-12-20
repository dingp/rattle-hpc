#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --nodes=1
#SBATCH --job-name=arm-probe
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
for cpu in 'gcc -march=armv8-a -mtune=generic' 'gcc -mcpu=neoverse-v2'; do
    CC="$cpu" python3 -B -u hpc/arm/test_ops.py
done
srun -N1 -n1 -c1 --cpu-bind=cores python3 -B -u hpc/arm/probe.py
