#!/bin/bash
#SBATCH --time=00:28:00
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=16
#SBATCH --job-name=arm-measure
# SPDX-License-Identifier: Apache-2.0
# Submit study, replicate, levels, mpi, convert, mpi-convert, or mpi-levels LEVEL.
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
unset RH_PANEL RH_PROFILE RH_DUMP_SOLUTION RH_SOLVE RH_LOOKAHEAD
python3 -B -u hpc/arm/runner.py "$@"
