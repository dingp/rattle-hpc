#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Invoke from a fresh staged directory on shared storage. Retain logs privately.
set -euo pipefail
umask 077
submit() {
    local file=$1
    shift
    sbatch --wait --output="study-${file##*/}-%j.log" "hpc/$file.sbatch" "$@"
}
if [[ ! -x suite/build/levels/ref-O3/xhpl ]]; then submit arm/reference; fi
if [[ ! -x apps/O3/grace/hpl ]]; then submit arm/build; fi
submit aarch64/build
submit aarch64/variants-build panel gpu
for group in direct local panel; do submit aarch64/check "$group"; done
python3 -B hpc/aarch64/validation.py next
submit aarch64/kernels
for kind in mpi-first mpi hpl profile panels; do submit aarch64/run "$kind"; done
submit aarch64/run panels --confirm 16 4 --confirm 4 4
submit aarch64/gpu
submit aarch64/gpu blocks
python3 -B hpc/aarch64/analyze.py next/data
