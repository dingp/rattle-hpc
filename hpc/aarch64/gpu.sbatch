#!/bin/bash
#SBATCH --time=00:25:00
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=2
#SBATCH --gpus-per-task=1
#SBATCH --job-name=aarch64-resident
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
unset UCX_TLS
case ${1:-gpu} in
    gpu|blocks) python3 -B -u hpc/aarch64/"${1:-gpu}".py ;;
    *) exit 2 ;;
esac
