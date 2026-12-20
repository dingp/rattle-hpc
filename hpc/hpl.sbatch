#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=2
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-hpl
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/bench.sh"
python3 -B -u hpc/hpl.py "${1:-study}"
