#!/bin/bash
#SBATCH --time=00:15:00
#SBATCH --nodes=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=2
#SBATCH --gpus-per-task=1
#SBATCH --job-name=arm-gpu
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
# Allow CUDA-aware transports for device pointers in this pilot.
unset UCX_TLS RH_DUMP_SOLUTION RH_PROFILE
export BUILD_DIR="$W/apps/O3/gpu" RH_PANEL=blocked RH_SOLVE=blas RH_LOOKAHEAD=0
mkdir -p "$BUILD_DIR" results
read -r -a blas <<< "$(pkg-config --cflags --libs openblas)"
mpicc -std=gnu11 -O3 -mcpu=neoverse-v2 -ffp-contract=off -fno-strict-aliasing -pthread \
    -DTARGET_HPL -DRH_CUDA -I"$CUDA_HOME/include" suite/src/{driver,bridge,gpu}.c \
    apps/O3/grace/hpl.o "${blas[@]}" -L"$CUDA_HOME/lib64" -lcublas -lcudart -lm -o "$BUILD_DIR/hpl"
python3 -B -u suite/tests/gpu.py
cp "results/gpu-$SLURM_JOB_ID.csv" "$DATA/gpu.csv"
