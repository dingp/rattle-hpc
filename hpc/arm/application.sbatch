#!/bin/bash
#SBATCH --time=00:25:00
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=16
#SBATCH --job-name=arm-app
# SPDX-License-Identifier: Apache-2.0
# Reuse the suite's independent application tests in a private directory.
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
unset RH_PANEL RH_PROFILE RH_DUMP_SOLUTION RH_SOLVE RH_LOOKAHEAD
export BUILD_DIR="$W/apps/O3/grace" EXTRA_REF="$BENCHMARK_ROOT/build/levels/ref-O3"
work="$W/application-$SLURM_JOB_ID"
mkdir -p "$work/build/levels" "$work/results"
cd "$work"
ln -s "$BUILD_DIR/hpl" build/hpl
ln -s "$EXTRA_REF" build/reference
ln -s "$EXTRA_REF" build/levels/ref-O3
ln -s "$BUILD_DIR" build/levels/port-O3-o3
cp -R "$BENCHMARK_ROOT/tests" .
# Preserve the two-physical-core budget for all five depth comparisons.
sed -i 's/"-c4"/"-c2"/g' tests/methods.py
# One physical core per rank for the other host-only experiments.
sed -i "s/'-c2'/'-c1'/g; s/\"-c2\"/\"-c1\"/g" tests/{panels,hpl_dat,extra}.py

collect() {
    cp "results/$1-$SLURM_JOB_ID.csv" "$DATA/$1.csv"
    cp "results/$1-$SLURM_JOB_ID-trials.csv" "$DATA/$1-trials.csv"
}
case "$1" in
    methods)
        python3 -B -u tests/methods.py --compare
        collect depth
        ;;
    panels)
        python3 -B -u tests/nbc.py
        collect nbc
        python3 -B -u tests/panels.py
        collect panels
        python3 -B tests/test_hpl_dat.py
        python3 -B -u tests/hpl_dat.py
        collect dat
        cp "results/dat-$SLURM_JOB_ID.dat" "$DATA/grid.dat"
        ;;
    *) exit 2 ;;
esac
