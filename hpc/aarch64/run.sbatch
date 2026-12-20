#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=16
#SBATCH --job-name=aarch64-study
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
[[ $SLURM_JOB_NUM_NODES == 2 ]]
case $1 in
    panels) shift; python3 -B -u hpc/aarch64/panels.py "$@" ;;
    mpi|mpi-first|hpl|profile) python3 -B -u hpc/aarch64/compare.py "$1" ;;
    *) exit 2 ;;
esac
