#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --job-name=rattle-scale
# SPDX-License-Identifier: Apache-2.0
# Pass the node count, ranks per node and cores per rank at submission.
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
export UCX_TLS="${SCALE_TLS:-self,sm,ib}"
echo "UCX_TLS=$UCX_TLS"
[[ $SLURM_JOB_NUM_NODES -ge 2 ]]
export DATA="$SCALE/data/$SLURM_JOB_ID"
mkdir -p "$DATA"
echo "Allocation nodes=$SLURM_JOB_NUM_NODES hosts=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | wc -l)"
study=$1
shift
case $study in
    hpl) exec python3 -B -u hpc/scale/solve.py "$@" ;;
    mpi) exec python3 -B -u hpc/scale/mpi.py "$@" ;;
    *) exit 2 ;;
esac
