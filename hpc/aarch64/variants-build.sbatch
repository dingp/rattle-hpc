#!/bin/bash
#SBATCH --time=00:12:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --job-name=variants-build
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
if (( $# == 0 )); then set -- panel gpu; fi
for v in "$@"; do
    case $v in gpu|panel) ;; *) exit 2 ;; esac
    dir=$HPC_RUN/$v
    python3 -B hpc/aarch64/variant.py "$v" "$dir"
    gcc "${common[@]}" -c "$dir/hpl.c" -o "$dir/hpl.o"
    adapter=(hpc/aarch64/tuning.c)
    if [[ $v == gpu ]]; then
        read -r -a mpi <<< "$(mpicc --showme:compile)"
        nvcc -O3 -std=c++17 -arch=sm_100 "${mpi[@]}" -c hpc/aarch64/gpu.cu -o "$dir/gpu.o"
        adapter=(-DRH_CUDA -I"$CUDA_HOME/include" "$dir/gpu.o" -L"$CUDA_HOME/lib64" -lcublas -lcudart -lstdc++)
    fi
    mpicc "${common[@]}" -DTARGET_HPL suite/src/{driver,bridge}.c "$dir/hpl.o" \
        "${adapter[@]}" "${blas[@]}" -lm -o "$dir/hpl"
    (cd "$dir"; sha256sum hpl hpl.o src/{panel,hpl}.rt)
done
echo "VARIANTS PASS"
