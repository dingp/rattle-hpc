#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# From a directory prepared by stage.sh. Run jobs in series for easy accounting.
set -euo pipefail
umask 077
launch() {
    local script=$1
    shift
    sbatch --wait --output="$script-%j.log" "hpc/arm/$script.sbatch" "$@"
}
launch reference
launch build
launch build convert
launch check
launch check convert
python3 -B hpc/arm/validation.py
launch probe
for study in levels study replicate mpi convert mpi-convert; do
    launch measure "$study"
done
for level in O0 O1 O2 O3 lto; do
    launch measure mpi-levels "$level"
done
launch application methods
launch application panels
launch gpu
python3 -B hpc/arm/analyze.py data
