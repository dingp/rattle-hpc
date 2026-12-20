#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=aarch64-graphs
# SPDX-License-Identifier: Apache-2.0
# Use the previously built host exporter for the two independent HPL changes.
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
: "${HOST_ROUND:?Set HOST_ROUND to the pinned x86 Mid exporter directory}"
ulimit -s 65536
out="$HPC_RUN/variants-$SLURM_JOB_ID"
mkdir "$out"
if (( $# == 0 )); then set -- panel gpu; fi
for variant in "$@"; do
    [[ $variant == panel || $variant == gpu ]]
    folder="$out/$variant"
    mkdir "$folder"
    cp -R "$BENCHMARK_ROOT/src" "$folder/src"
    patch -d "$folder/src" -p1 < "hpc/aarch64/$variant.patch"
    "$HOST_ROUND/arm-host" bodies --library-crates core --crate-name hpl --output "$folder/hpl.bodies" \
        --interface "$HOST_ROUND/core.interface" --codegen-interface "$HOST_ROUND/core.codegen-interface" "$folder/src/hpl.rt"
    "$HOST_ROUND/arm-host" object --threads 1 -O3 --whole-program --library-crates core --crate-name hpl \
        --output "$folder/hpl.object" "$folder/hpl.bodies" "$HOST_ROUND/core.bodies" > "$folder/hpl.mid"
    gzip -9nc "$folder/hpl.mid" > "$out/$variant.mid.gz"
    wc -l "$folder/hpl.mid"
done
