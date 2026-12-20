# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
export HPC_RUN="$W/next" DATA="$W/next/data"
mkdir -p "$DATA"
unset RH_PROFILE RH_DUMP_SOLUTION RH_NETLIB_FIXTURE RH_PANEL_STRIP RH_PANEL_ROWS RH_PANEL_WIDTH
common=(-std=gnu11 -O3 -mcpu=neoverse-v2 -ffp-contract=off -fno-strict-aliasing -pthread)
read -r -a blas <<< "$(pkg-config --cflags --libs openblas)"
