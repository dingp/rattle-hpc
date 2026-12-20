# SPDX-License-Identifier: Apache-2.0
# Source in a Slurm batch shell. Only compute nodes have the target ISA.
umask 077
cd "$SLURM_SUBMIT_DIR" || exit 1
export W=$PWD BENCHMARK_ROOT="$PWD/suite" HPC_RUN="$PWD" DATA="$PWD/data"
[[ $(uname -m) == aarch64 ]] || exit 1
set +u
# Set ARM_PE for a site environment, or supply the tools on PATH.
if [[ -n ${ARM_PE:-} ]]; then
    source "$ARM_PE/bin/activate.sh" || exit 1
fi
if ! pkg-config --exists openblas; then module load openblas || exit 1; fi
set -euo pipefail
ulimit -s 65536
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 SLURM_MPI_TYPE=pmix
export UCX_TLS=self,sm,rc
mkdir -p "$DATA"
