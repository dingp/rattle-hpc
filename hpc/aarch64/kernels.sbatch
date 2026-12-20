#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --nodes=1
#SBATCH --job-name=aarch64-kernel
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
srun -N1 -n1 -c1 --cpu-bind=cores python3 -B -u hpc/aarch64/kernels.py
