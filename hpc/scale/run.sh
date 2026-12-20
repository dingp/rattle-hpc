#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# From a fresh directory prepared by hpc/scale/stage.sh. Submit in order.
set -euo pipefail
umask 077
nodes=${1:?Specify the permitted number of compute nodes, at least 2}
[[ $nodes =~ ^[1-9][0-9]*$ && $nodes -ge 2 ]]
out=$PWD/scale/measurements
mkdir -p scale
mkdir "$out"
submit() {
    local label=$1
    shift
    job=$(sbatch --wait --parsable --output="$label-%j.log" "$@")
    job=${job%%;*}
    [[ $job =~ ^[0-9]+$ ]]
    echo "Completed $label job $job"
    if [[ -d scale/data/$job ]]; then
        cp "scale/data/$job/"*.csv "$out/"
    fi
}
submit reference hpc/scale/baseline.sbatch
submit tools hpc/scale/tools.sbatch
submit direct hpc/scale/direct.sbatch
cp scale/data/native-assembly.csv "$out/"
submit source hpc/scale/source.sbatch
submit grammar hpc/scale/grammar.sbatch
submit checks --exclusive hpc/scale/check.sbatch
submit self hpc/scale/self.sbatch
driver="$PWD/scale/self-$job/rattle-arm-2"
submit pilot -N "$nodes" --ntasks-per-node=32 -c2 hpc/scale/run.sbatch hpl --ppn 32 --quick --tag pilot
submit primary -N "$nodes" --ntasks-per-node=64 -c2 hpc/scale/run.sbatch hpl --ppn 64 --tag primary
submit point --exclusive -N2 --ntasks-per-node=1 -c1 hpc/scale/run.sbatch mpi --ppn 1 --group point
submit tags -N "$nodes" hpc/scale/payload.sbatch "$driver"
for group in basic exchange stability; do
    submit "$group" -N "$nodes" --ntasks-per-node=64 -c1 hpc/scale/run.sbatch mpi --ppn 64 --group "$group"
done
python3 -B hpc/scale/analyze.py "$out"
