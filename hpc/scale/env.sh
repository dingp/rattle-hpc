# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"
export SCALE="$W/scale" DATA="$W/scale/data"
export RUST_BACKTRACE=1
mkdir -p "$SCALE/apps" "$DATA"
if [[ -x $W/toolchain/bin/rustc ]]; then
    export PATH="$W/toolchain/bin:$PATH"
    export RUSTC="$W/toolchain/bin/rustc"
fi
unset RH_PROFILE RH_DUMP_SOLUTION RH_NETLIB_FIXTURE
common=(-std=gnu11 -O3 -mcpu=neoverse-v2 -ffp-contract=off -fno-strict-aliasing -pthread)
read -r -a blas <<< "$(pkg-config --cflags --libs openblas)"
